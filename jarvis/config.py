"""Chargement de config.yaml et du fichier .env."""
from __future__ import annotations

import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

DEFAULTS = {
    "assistant": {"nom": "Jarvis", "appellation": "JB", "tutoiement": True, "genre": "feminin", "langue": "fr",
                  "ton": "sobre"},
    "cerveau": {
        "fournisseur": "forfait",
        "renfort_claude": True,
        "modele_forfait": "sonnet",
        "modele": "claude-opus-5-5",
        "effort": "medium",
        "delai_max": 90,
        "recherche_web": True,
        "ollama_url": "http://localhost:11434",
        "ollama_modele": "qwen3:14b",
        "aiguillage": True,
        "ollama_reflexion": False,
        "ollama_garde": "30m",
        "ollama_contexte": 16384,
    },
    "voix": {
        "mot_reveil": "jarvis",
        "seuil_reveil": 0.5,
        "raccourci": "ctrl+alt+j",
        "whisper_modele": "small",
        "whisper_reveil": "base",
        "whisper_device": "auto",
        "whisper_modele_carte": "large-v3-turbo",
        "faisceau_court": 1,
        "phrase_courte": 6,
        "fin_vad": 0.7,
        "flux": True,
        "coupure": True,
        "coupure_sensibilite": 1.8,
        "coupure_mots": [],
        "phrases_max": 3,
        "tts": "edge",
        "tts_voix": "fr-FR-DeniseNeural",
        "tts_voix_locale": "fr_FR-siwis-medium",
        "tts_vitesse": "+8%",
        "suivi_secondes": 5,
        "silence_fin": 1.3,
        "micro": None,
    },
    "securite": {"confirmations": False},
    "interface": "forme",
    "interface_options": {"delai_repli": 7, "taille": 1.0},
    "navigateur": {"canal": "msedge", "invisible": False},
    "surveillance": True,
    "bilan_automatique": True,
    "memoire_automatique": True,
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
                 "hauteur": 1024, "delai_max": 1800},
    "travaux": {"actif": False, "etapes_max": 12, "essais": 2, "etapes_par_jour": 40, "calme": 45},
    "missions": {"modele": "sonnet", "terminal": False, "etapes_max": 80},
    "applications": {},
}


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
        config = _merge(config, json.loads((DATA / "reglages_voix.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return config
