"""API ajoutées par l'utilisateur depuis les paramètres : Jarvis les appelle sans jamais voir leur clé."""
from __future__ import annotations

import json
import os
from urllib.parse import urlparse

from .. import coffre
from .registry import tool

MAX_REPONSE = 6000


def _question(args: dict) -> str:
    if str(args.get("methode") or "GET").upper() == "GET" or args.get("action") != "appeler":
        return ""
    return f"Envoyer une requête {str(args.get('methode')).upper()} à l'API {args.get('nom')} ?"


@tool("api_externe",
      "Appelle une API que l'utilisateur a ajoutée dans les paramètres de Jarvis (écran « Clés et API »). "
      "Action 'lister' : les API disponibles, leur adresse et leur description. Action 'appeler' : nom de l'API, "
      "chemin après l'adresse de base (ex. /v1/search), méthode, paramètres d'adresse et corps JSON. La clé est "
      "ajoutée toute seule : ne la demande jamais, ne la mets jamais dans les paramètres.",
      {"action": {"type": "string", "enum": ["lister", "appeler"]}, "nom": {"type": "string"},
       "chemin": {"type": "string"}, "methode": {"type": "string", "enum": ["GET", "POST", "PUT", "PATCH", "DELETE"]},
       "parametres": {"type": "object"}, "corps": {"type": "object"}}, ["action"], confirm=_question)
def api_externe(action: str, nom: str = "", chemin: str = "", methode: str = "GET", parametres: dict | None = None,
                corps: dict | None = None) -> str:
    apis = coffre.apis_public()
    if action != "appeler":
        if not apis:
            return "Aucune API ajoutée. Il peut en ajouter dans les paramètres de Jarvis, écran « Clés et API »."
        return "\n".join(f"- {a['nom']} : {a['url']} — {a['description'] or 'sans description'}"
                         + ("" if a["auth"] == "aucune" or a["cle_presente"] else " (clé manquante)") for a in apis)
    try:
        slug = coffre.api_slug(nom)
    except ValueError as e:
        return f"ERREUR : {e}."
    api = next((a for a in apis if a["nom"] == slug), None)
    if api is None:
        return f"ERREUR : API inconnue. Disponibles : {', '.join(a['nom'] for a in apis) or 'aucune'}."
    path = str(chemin or "").strip()
    if "://" in path or path.startswith("//") or "@" in path.split("?")[0] or "\\" in path:
        return "ERREUR : le chemin doit rester sur l'adresse de cette API (ex. /v1/search)."
    url = api["url"] + ("/" + path.lstrip("/") if path else "")
    if urlparse(url).hostname != urlparse(api["url"]).hostname:
        return "ERREUR : le chemin doit rester sur l'adresse de cette API."
    headers, params = {"Accept": "application/json"}, dict(parametres or {})
    if api["auth"] != "aucune":
        key = os.environ.get(api["cle"], "")
        if not key:
            return (f"ERREUR : la clé de l'API {slug} n'est pas enregistrée. Il doit la saisir dans les paramètres "
                    "de Jarvis, écran « Clés et API ».")
        if api["auth"] == "bearer":
            headers["Authorization"] = f"Bearer {key}"
        elif api["auth"] == "entete":
            headers[api["champ"]] = key
        else:
            params[api["champ"]] = key
    import requests
    method = str(methode or "GET").upper()
    r = requests.request(method, url, params=params, headers=headers, timeout=25, allow_redirects=False,
                         json=corps if corps and method != "GET" else None)
    if 300 <= r.status_code < 400:
        return f"ERREUR : l'API renvoie vers une autre adresse ({r.status_code}) ; je ne suis pas la redirection avec la clé."
    try:
        body = json.dumps(r.json(), ensure_ascii=False)
    except ValueError:
        body = r.text
    body = coffre.mask(body)
    more = f"\n[… réponse tronquée, {len(body)} caractères en tout]" if len(body) > MAX_REPONSE else ""
    head = f"{'ERREUR : ' if r.status_code >= 400 else ''}Réponse {r.status_code} de {slug}"
    return f"{head} :\n{body[:MAX_REPONSE]}{more}"
