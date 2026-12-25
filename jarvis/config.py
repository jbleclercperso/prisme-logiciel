"""Chargement de config.yaml et du fichier .env."""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

DEFAULTS = {
    "assistant": {"nom": "Jarvis", "appellation": "JB", "tutoiement": True, "genre": "feminin", "langue": "fr",
                  "ton": "sobre",
                  "reponses": "conversation"},    # conversation = réponses développées, naturelles | bref = une ou deux phrases
    "cerveau": {
        "fournisseur": "auto",          # auto = local, sauf installation déjà en service sur le forfait Claude
        "renfort_claude": "auto",       # auto = relais vers Claude seulement en mode mixte (choisi par lui) et connexion faite
        "temoin_sonore": True,          # 0.40 : petit son au passage sur Claude (montant) et au retour en local (descendant)
        "temoin_volume": 0.35,          # 0..1 : volume de ces sons (discret)
        "modele_forfait": "sonnet",
        "modele": "claude-opus-5-5",
        "effort": "medium",
        "delai_max": 90,
        "approfondi": True,             # 0.45 : panne, achat, démarche, décision : recherches recoupées avant de répondre
        "recherche_web": True,
        "ollama_url": "http://127.0.0.1:11434",
        "ollama_modele": "",            # ancien réglage (avant les profils) : repris comme modèle du profil généraliste
        "ollama_demarrage": True,       # lancer le service Ollama s'il est installé mais arrêté
        "profil": "generaliste",
        "profils": {},                  # complétés par PROFILS ci-dessous
        "aiguillage": True,
        "ollama_reflexion": False,
        "ollama_garde": -1,             # 0.39 : modèle gardé sans limite (ComfyUI le fait partir quand il génère)
        "fenetre_auto": True,           # 0.45 : fenêtre choisie selon la place sur la carte (8192, 16384 ou 32768), une fois au chargement
        "ollama_contexte": 16384,        # 0.44 : fixe ; 21/12 : 16 384, la conversation y tient
        "resident_contexte": 8192,       # 21/12 : la fenêtre du petit modèle d'appoint, à part : 0,6 Go de carte en moins
        "resident": "",                 # 0.45 : petit modèle toujours prêt ; vide = le meilleur petit déjà installé ; non = aucun
        "debit_min": 12,                # 0.45 : jetons/s sous lesquels un modèle à cheval sur la mémoire vive est laissé de côté
        "essai_minutes": 25,            # 0.45 : durée maximale de « teste mes modèles »
        "intelligence": "max",          # 0.45 : max = ComfyUI fermé, le gros modèle a la carte pour lui seul (grand.py) | equilibre
        "grand": "",                    # le gros modèle à utiliser ; vide = automatique (le gagnant de « installe le meilleur modèle »)
        "fenetres": {},                 # {modèle: jetons} : la plus grande fenêtre qui le laisse entier sur la carte (mesurée à l'installation)
    },
    "voix": {
        "mot_reveil": "jarvis",
        "muet": False,                  # true = voix coupée : réponses seulement écrites, en grand (« mode muet », « reparle »)
        "raccourci_muet": "ctrl+alt+m", # coupe ou remet la voix d'une touche
        "seuil_reveil": 0.5,
        "raccourci": "ctrl+alt+j",
        "whisper_modele": "small",
        "whisper_reveil": "base",
        "whisper_device": "auto",
        "whisper_modele_carte": "large-v3-turbo", "whisper_calcul_carte": "int8_float16",
        "faisceau_court": 5,
        "phrase_courte": 6,
        "fin_vad": 0.55,
        "flux": True,
        "coupure": True,
        "coupure_sensibilite": 1.8,
        "coupure_mots": [],
        "phrases_max": 3,
        "tts": "edge",
        "tts_voix": "fr-FR-VivienneMultilingualNeural",
        "tts_voix_locale": "fr_FR-siwis-medium",
        "tts_neural_moteur": "pocket",
        "tts_neural_langue": "french",
        "tts_neural_voix": "estelle",
        "tts_neural_device": "cpu",
        "tts_vitesse": "+8%",
        "suivi_secondes": 5,
        "volume": 100,
        "conversation": "continue",
        "conversation_veille": 45,
        "pause_longue": 2.5,
        "pause_dictee": 2.5,
        "duree_max": 300,
        "transcription_directe": True,
        "appui_parler": "ctrl droite",
        "silence_fin": 1.3,
        "micro": None,
    },
    "securite": {"confirmations": False},
    "interface": "forme",
    "interface_options": {"delai_repli": 7, "taille": 1.0,
                          "clic": "carte",              # clic sur la goutte : carte (ouvre la fenêtre) | parler
                          "raccourci": "ctrl+alt+space",    # montre ou range la fenêtre
                          "zone_notification": True},
    "navigateur": {"canal": "msedge", "invisible": False},
    "surveillance": True,
    "bilan_automatique": True,
    "memoire_automatique": True,
    "rappels_proposes": True,           # 0.45 : « je dois rappeler le couvreur jeudi » → propose une fois un rappel
    "habitudes": True,                  # 0.45 : ce que le modèle a réussi se refait ensuite sans lui ; ses mots, ses horaires
    "routines_proposees": True,         # « tous les matins tu ouvres X, Y, Z : je te le fais d'un mot ? », une seule fois
    "competences_automatiques": False,
    "ordres_directs": True,
    "rappel_automatique": True,
    "index": {"actif": True, "dossiers": ["documents", "bureau", "telechargements"], "mails": True,
              "mails_jours": 180, "taille_max_mo": 30},
    "rapport_matin": "08:30",
    "ville": "",
    "port": "",
    "veille": [],
    "tele": {"adresse": "", "adb": ""},
    "creation": {"comfyui_url": "http://127.0.0.1:8188", "dossier": "", "recettes": "", "largeur": 1024,
                 "hauteur": 1024, "delai_max": 1800,
                 "lancement": "",       # chemin du lanceur de ComfyUI (.bat) : Jarvis le lance quand il en a besoin
                 "demarrage": "demande"},   # demande = lancé à la première création | toujours = gardé en marche | false
    "artefacts": {                      # 0.39 : la fenêtre d'aperçu (gros fichiers, place prise, fiches)
        "reponses": "auto",             # 0.45 : auto (documents et petites cartes) | documents | jamais (« arrête les encadrés »)
        "duree_carte": 40,              # secondes avant qu'une petite carte s'efface toute seule (0 = jamais)
        "theme": "sombre",              # sombre | clair (aussi dans le menu … de l'encadré)
        "recherche": True},             # les résultats d'une recherche web s'y affichent aussi, en cartes cliquables
    "ressources": {
        "actif": True,                  # surveillance de la mémoire vive et de la carte graphique
        "periode": 8,                   # secondes entre deux mesures (0.39 : 20 → 8, ComfyUI repris plus vite)
        "partage": True,                # un seul gros occupant sur la carte : modèle local OU ComfyUI
        "liberer_comfyui": True,        # après une génération, ComfyUI rend la carte (le modèle local y revient)
        "alerte_ram": 92,               # % de mémoire vive à partir duquel Jarvis prévient
        "alerte_carte": 97,
        "marge_mo": 1500,
    },
    "maj": {"verifier": True},        # regarder s'il existe une version validée plus récente (annoncée, jamais installée seule)
    "services": {
        "actif": True,                  # relancer seul un service utile qui s'est arrêté (Ollama, Hermes, outils)
        "periode": 60,
        "essais": 3,
        "repos": 600,
        "reprise": True,                # proposer de reprendre le travail interrompu par un arrêt du PC
    },
    "projets": {
        "actif": True,                  # espace de travail par projet (dossier, Git, historique, mémoire)
        "dossier": "",                  # vide = Documents/Jarvis/projets
        "suite": True,                  # projet ouvert : « ajoute… », « corrige… » vont au projet
        "veille_minutes": 30,           # au-delà de ce silence sur le projet, ces phrases redeviennent ordinaires
        "verifier": True,               # après chaque travail : tests et lancement, par Jarvis lui-même
        "lancer_apres": True,           # lancer le programme après chaque travail
        "corrections_max": 2,           # corrections redemandées à Hermes quand le contrôle échoue
        "delai_test": 180,              # secondes au plus pour les tests
        "observation": 6,               # secondes d'observation après le lancement (plantage immédiat)
        "editeurs": {},                 # nom dit → chemin du programme (en plus de VS Code et Android Studio)
    },
    "blender": {"chemin": "", "delai_max": 600},
    "hermes": {
        "actif": True,                  # confier les demandes complexes à Hermes Agent, s'il est installé
        "url": "http://127.0.0.1:8642",
        "demarrage": True,              # lancer sa passerelle si elle est arrêtée
        "aiguillage": True,             # reconnaître seul une demande complexe (sinon : « demande à Hermes… »)
        "profil": "generaliste",        # profil de modèle local donné à Hermes (variante à 64 000 jetons)
        "contexte": 64000,
        "delai_max": 1800,              # secondes au plus pour un travail
        "session": "jour",              # jour = il garde le fil de la journée | demande = repart de zéro
        "mcp_port": 8765,               # serveur d'outils de Jarvis, pour Hermes (machine seule)
        "outils": [],                   # outils de Jarvis offerts à Hermes ; vide = sélection d'origine ; « tous »
    },
    "travaux": {"actif": False, "etapes_max": 12, "essais": 2, "etapes_par_jour": 40, "calme": 45},
    "missions": {"modele": "sonnet", "terminal": False, "etapes_max": 80},
    "generations": {                    # 0.42 : barre « Générations du Studio » (jarvis/generations.py), lecture seule ; coupée d'origine : l'encadré a son bandeau (studio_app.suivi)
        "actif": False, "adresse": "http://127.0.0.1:8190", "rythme": 2.5, "repos": 20, "garde_min": 10,
        "notification": True, "voix": False, "lignes_max": 10},
    "alertes": {                        # 0.40 : alertes à seuils, dites une fois par franchissement (jarvis/alertes.py)
        "actif": True, "periode": 300, "voix": True, "encadre": True, "bulle": False, "silence": "22:30-08:00",
        "claude_semaine": [25, 50, 75, 90],     # % de la limite hebdomadaire du forfait Claude
        "claude_5h": [],                        # % de la limite des 5 heures (option, ex. [80, 95])
        "disque_go": [50, 20, 10],              # Go libres restants, par disque
        "disques": [], "mails_suivis": True, "mails_heure": "09:30", "mails_jours": 2, "carte_temperature": 85},
    "telephone": {                      # 0.40 : fichiers envoyés au téléphone par LocalSend (réseau local)
        "actif": True, "nom": "", "adresse": "", "port": 53317, "pin": "", "telegram": True, "page": True,
        "port_page": 53318},
    "emails": {                         # 0.40 : mails suivis = étoile | libelle | important
        "suivi": "etoile", "libelle": "Suivi", "anciennete_jours": 0, "signature": "", "brouillons": True},
    "applications": {},
}


# Profils de modèles locaux. Les noms de modèles se changent dans config.yaml (cerveau.profils), jamais ici.
PROFILS = {
    "generaliste": {"modele": "qwen3.5:9b-q4_K_M", "pour": "conversation, outils, documents",
                    "alias": ["general", "generale", "normal", "normale", "standard", "principal"]},
    "abliterated": {"modele": "huihui_ai/qwen3.5-abliterated:9b", "pour": "conversation ouverte, sans filtre",
                    "alias": ["sans filtre", "libre", "ouvert", "non censure", "sans censure", "abliterate",
                              "oblitere", "debride"]},
    "developpement": {"modele": "mimo-v2.6:9b-q4_K_M", "pour": "programmation et problèmes techniques", "contexte": 16384,
                      "alias": ["dev", "code", "codage", "programmation", "developpeur", "technique"]},
    "rapide": {"modele": "qwen3.5:4b-q4_K_M", "pour": "réponses simples, très faible délai",
               "alias": ["leger", "legere", "vite", "express", "petit"]},
    # 26 milliards dont 4 actifs à la fois (0.45) : sur une carte de 16 Go il déborde un peu et reste vif. Un 27 milliards
    # DENSE (qwen3.8:27b, 18 Go) est déconseillé ici : tous ses poids servent à chaque mot, donc ce qui dépasse de la
    # carte est relu en mémoire vive à chaque jeton (quelques jetons/s) ; sa version 3 bits (11 Go) tient entière, elle.
    # Installer-gros-modele.bat mesure les candidats. contexte : 16 000 jetons, que ces modèles paient peu (grand.fenetre).
    "gros": {"modele": "gemma4:26b-a4b-it-qat", "pour": "conversation riche et raisonnement, plus lent",
             "delai_max": 240, "contexte": 16384,
             "alias": ["grand", "grande", "costaud", "puissant", "puissante", "intelligent", "intelligente", "fort",
                       "lourd", "gros modele", "grand modele", "26", "26 milliards", "27", "27 milliards", "32 milliards", "complet"]},
}
LOCAL = ("ollama", "mixte")


def ecrire_texte(path: Path, texte: str) -> None:
    """Écrit un fichier de data/ d'un coup, jamais à moitié : à côté, puis à sa place. Windows refuse le remplacement tant
    qu'un autre fil (ou l'antivirus) lit le fichier : réessayé 0,4 s."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
    tmp.write_text(texte, encoding="utf-8")
    for essai in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if essai == 19:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.02)


def resolve(config: dict, user: dict | None = None) -> dict:
    """Complète la configuration du cerveau : profils de modèles, et sens de « fournisseur: auto ».
    auto = local d'abord ; mais une installation déjà en service sur le forfait Claude (une conversation
    Claude y a été gardée) reste sur le forfait tant que son propriétaire n'a pas demandé le local."""
    c = config["cerveau"] = dict(config["cerveau"])     # copie : les réglages d'origine ne sont jamais modifiés
    asked = dict((user or {}).get("cerveau") or {})
    given_all = c.get("profils") or {}
    profils = {}
    for name in list(PROFILS) + [n for n in given_all if n not in PROFILS]:
        given = given_all.get(name)
        given = {"modele": given} if isinstance(given, str) else dict(given or {})
        profils[str(name)] = {**PROFILS.get(name, {}), **given}
    old = str(asked.get("ollama_modele") or "").strip()
    if old and "generaliste" not in (asked.get("profils") or {}):
        profils["generaliste"]["modele"] = old          # config d'avant la 0.32 : son modèle reste le sien
    c["profils"] = profils
    if c.get("profil") not in profils:
        c["profil"] = "generaliste"
    kind = str(c.get("fournisseur") or "auto").strip().lower()
    kind = {"local": "ollama"}.get(kind, kind)
    c["fournisseur_choisi"] = kind != "auto"
    connected = claude_connecte()
    if kind == "auto":
        kind = _auto_choice(c)                  # 0.45 : 100 % local ; le mixte ne se choisit qu'avec son oui
    elif kind == "mixte" and _revenir_au_local():
        kind = "ollama"
    c["fournisseur"] = kind
    r = c.get("renfort_claude", "auto")         # auto = Claude seulement s'il a choisi le mixte, et que sa connexion est faite
    c["renfort_auto"] = str(r).strip().lower() in ("auto", "", "none")
    c["renfort_claude"] = (connected and kind == "mixte") if c["renfort_auto"] else (
        r is True or str(r).strip().lower() in ("true", "oui", "1", "yes"))
    return config


def claude_connecte() -> bool:
    """La connexion Claude (Connexion-Claude.bat) est-elle faite et a-t-elle déjà servi à Jarvis ? Il faut le
    jeton du compte Claude (fichier .credentials.json de Claude Code) ET une conversation Claude déjà menée par
    Jarvis (data/session.json, écrit après une réponse réussie par le forfait). Lecture de fichiers seulement :
    pas de lancement de Claude Code au démarrage."""
    import json
    if not (DATA / "session.json").exists():
        return False
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    try:
        oauth = json.loads((home / ".credentials.json").read_text(encoding="utf-8")).get("claudeAiOauth") or {}
    except (OSError, ValueError, AttributeError):
        return False
    return bool(oauth.get("refreshToken") or oauth.get("accessToken"))


def _revenir_au_local() -> bool:
    """Une seule fois : la 0.40 avait changé d'office « tout local » en « mixte » (data/mixte_040.json). JB veut du 100 %
    local (20/12) : son choix lui est rendu. « Passe en mode mixte » ensuite, avec un oui, reste respecté."""
    mark = DATA / "mixte_040.json"
    fait = lire_json(mark, {})
    if fait.get("avant") != "ollama" or fait.get("rendu"):
        return False
    try:
        ecrire_json(mark, {**fait, "rendu": True})
        saved = lire_json(DATA / "reglages_voix.json", {})
        if str((saved.get("cerveau") or {}).get("fournisseur") or "").lower() != "mixte":
            return False
        save_setting("cerveau", "fournisseur", "ollama")
    except OSError:
        return False
    return True


def _ollama_ready(c: dict) -> bool:
    """Ollama est-il déjà en service sur ce PC, avec au moins un modèle ?"""
    try:
        from . import local
        cfg = {"cerveau": c}
        if not local.version(cfg) and local.program() and c.get("ollama_demarrage", True):
            local.start(cfg, wait=15)
        return bool(local.models(cfg))
    except Exception:
        return False


def _auto_choice(c: dict) -> str:
    """« auto » = local d'abord. Local dès qu'Ollama est en service sur ce PC avec un modèle, ou sur une
    installation neuve. Forfait Claude seulement pour une installation qui a déjà servi et n'a pas Ollama.
    Le choix est gardé dans data/cerveau_auto.json ; un « forfait » gardé est revu si Ollama arrive ensuite."""
    import json
    path = DATA / "cerveau_auto.json"
    try:
        kind = json.loads(path.read_text(encoding="utf-8"))["fournisseur"]
    except (OSError, ValueError, KeyError):
        kind = ""
    if kind == "ollama":
        return kind
    used = kind == "forfait" or any((DATA / n).exists() for n in ("session.json", "journal", "memoire.json", "console.log"))
    ready = _ollama_ready(c) if used else False
    new = "ollama" if (ready or not used) else "forfait"
    if new != kind:
        try:
            DATA.mkdir(exist_ok=True)
            why = "Ollama déjà en service sur ce PC" if ready else ("installation déjà en service, sans Ollama" if used
                                                                    else "installation neuve")
            path.write_text(json.dumps({"fournisseur": new, "pourquoi": why}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return new


def fenetre_de(config: dict, modele: str) -> int:
    """La fenêtre mesurée pour ce modèle par « installe le meilleur modèle », 0 s'il n'en a pas."""
    vues = (config.get("cerveau") or {}).get("fenetres") or {}
    return next((int(v) for k, v in vues.items() if v and str(k).lower() == str(modele).lower()), 0)


def profile(config: dict, name: str | None = None) -> dict:
    """Le profil actif (ou celui demandé) : nom, modele, contexte, reflexion."""
    c = config["cerveau"]
    name = name or c.get("profil") or "generaliste"
    p = dict((c.get("profils") or {}).get(name) or PROFILS["generaliste"])
    forced = os.environ.get("JARVIS_OLLAMA_MODELE", "").strip()
    modele = forced or str(p.get("modele") or "")
    return {"nom": name, "modele": modele,
            "contexte": fenetre_de(config, modele) or int(p.get("contexte") or c.get("ollama_contexte", 8192)),
            "reflexion": bool(p.get("reflexion", c.get("ollama_reflexion", False))),
            "pour": str(p.get("pour") or ""), "alias": list(p.get("alias") or []),
            "delai_max": float(p.get("delai_max") or 0)}


def ecrire_json(path: Path, data, indent: int = 1) -> None:
    """Jamais de fichier à moitié écrit (ecrire_texte)."""
    import json
    ecrire_texte(path, json.dumps(data, ensure_ascii=False, indent=indent))


def lire_json(path: Path, vide):
    """Le contenu, ou `vide`. Un fichier abîmé est mis de côté (….abime.json) : l'écriture suivante ne l'effacera pas."""
    import json
    import shutil
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, type(vide)) else vide
    except OSError:
        return vide
    except ValueError:
        try:
            shutil.copy2(path, path.with_suffix(".abime.json"))
        except OSError:
            pass
        return vide


_reglages = threading.RLock()                   # la voix, la fenêtre et les alertes changent des réglages en même temps


def _changer_reglages(changer) -> None:
    with _reglages:
        path = DATA / "reglages_voix.json"
        saved = lire_json(path, {})
        changer(saved)
        ecrire_json(path, saved, 2)


def save_model(profil: str, modele: str) -> None:
    """Modèle choisi pour un profil (menu, voix) : gardé dans data/reglages_voix.json."""
    def poser(saved: dict) -> None:
        profils = saved.setdefault("cerveau", {}).setdefault("profils", {})
        if not isinstance(profils.get(profil), dict):       # ancienne forme : le nom du modèle seul
            profils[profil] = {}
        profils[profil]["modele"] = modele
    _changer_reglages(poser)


def save_setting(section: str | None, name: str, value) -> None:
    """Réglage changé à la voix : gardé dans data/reglages_voix.json, il prime sur config.yaml."""
    _changer_reglages(lambda saved: (saved.setdefault(section, {}) if section else saved).__setitem__(name, value))


def _merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_env(path: Path | None = None) -> None:
    """Lit .env (CLE=valeur) sans écraser les variables déjà définies."""
    path = path or ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        if value and not os.environ.get(key.strip()):
            os.environ[key.strip()] = value


def load_config(path: Path | None = None) -> dict:
    load_env()
    path = path or ROOT / "config.yaml"
    user = {}
    if path.exists():
        user = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    DATA.mkdir(exist_ok=True)
    config = _merge(DEFAULTS, user)
    try:                                    # réglages changés à la voix : ils priment sur config.yaml
        import json
        voice = json.loads((DATA / "reglages_voix.json").read_text(encoding="utf-8"))
        config = _merge(config, voice)
        user = _merge(user, voice)
    except (OSError, ValueError):
        pass
    try:                                    # clés enregistrées depuis les paramètres (chiffrées par Windows)
        from . import coffre
        coffre.load_into_env()
    except Exception as e:
        print(f"[coffre] {type(e).__name__}: {e}")
    config = resolve(config, user)
    try:                                    # modèles déjà présents dans Ollama : repris tels quels
        from . import local
        local.adopt(config)
    except Exception:
        pass
    return config
