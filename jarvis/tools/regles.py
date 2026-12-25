"""Règles « quand ceci arrive, fais cela » : Jarvis surveille quelques événements simples et, quand l'un se
produit, exécute l'instruction associée comme si on la lui disait."""
from __future__ import annotations

import fnmatch
import json
import os
import time
from pathlib import Path

from .. import config as _config
from .files import _norm, resolve
from .registry import runtime, tool

TRIGGERS = {
    "nouveau_fichier": "un fichier apparaît dans un dossier (valeur = dossier ; filtre = motif optionnel, ex. *.pdf)",
    "email_recu": "un e-mail non lu arrive (filtre = mot attendu dans l'expéditeur ou le sujet ; vide = tous)",
    "application_ouverte": "un logiciel est lancé (valeur = nom du programme, ex. photoshop)",
    "application_fermee": "un logiciel est fermé (valeur = nom du programme)",
    "batterie_sous": "la batterie passe sous un niveau, sur batterie (valeur = pourcentage)",
}
IGNORED = (".crdownload", ".part", ".tmp", ".download", "~")
MAX_PER_HOUR = 6                    # garde-fou : une règle ne peut pas vider le forfait en boucle
_state: dict[str, dict] = {}
_mail_check = 0.0


def _file():
    return _config.DATA / "regles.json"


def load() -> list[dict]:
    return _config.lire_json(_file(), [])


def _save(items: list[dict]) -> None:
    _config.ecrire_json(_file(), items, 2)


@tool("regle",
      "Crée, liste ou supprime une règle « quand ceci arrive, fais cela », que Jarvis applique ensuite toute "
      "seule. Déclencheurs : " + " ; ".join(f"{k} = {v}" for k, v in TRIGGERS.items())
      + ". Pour une heure fixe, utiliser planifier. L'instruction est rédigée comme une demande faite à Jarvis.",
      {"action": {"type": "string", "enum": ["ajouter", "lister", "supprimer"]},
       "nom": {"type": "string"},
       "declencheur": {"type": "string", "enum": list(TRIGGERS)},
       "valeur": {"type": "string"}, "filtre": {"type": "string"},
       "instruction": {"type": "string", "description": "Ce que Jarvis doit faire quand l'événement se produit."}},
      ["action"])
def regle(action: str, nom: str = "", declencheur: str = "", valeur: str = "", filtre: str = "",
          instruction: str = "") -> str:
    items = load()
    if action == "lister":
        return "\n".join(f"- {r['nom']} : quand {r['declencheur']} ({r.get('valeur') or r.get('filtre') or 'tous'})"
                         f" → {r['instruction']}" for r in items) or "Aucune règle."
    if action == "supprimer":
        if not nom.strip():
            return "ERREUR : quelle règle ? Il me faut son nom."
        kept = [r for r in items if nom.lower() not in r["nom"].lower()]
        partis = [r for r in items if r not in kept]
        if partis:
            _save(kept)
            from . import annulation
            annulation.record(f"suppression de la règle « {partis[0]['nom']} »", lambda: _save(load() + [r for r in partis if r not in load()]))
        return f"{len(items) - len(kept)} règle(s) supprimée(s)."
    if declencheur not in TRIGGERS or not nom or not instruction:
        return "ERREUR : il faut un nom, un déclencheur valide et une instruction."
    if declencheur == "nouveau_fichier" and not resolve(valeur or "telechargements").is_dir():
        return f"ERREUR : dossier introuvable : {resolve(valeur or 'telechargements')}"
    if declencheur == "batterie_sous" and not str(valeur).strip().isdigit():
        return "ERREUR : pour batterie_sous, la valeur est un pourcentage (ex. 20)."
    if declencheur in ("application_ouverte", "application_fermee") and not valeur:
        return "ERREUR : il faut le nom du programme."
    rule = {"nom": nom, "declencheur": declencheur, "valeur": valeur, "filtre": filtre, "instruction": instruction}
    _save([r for r in items if r["nom"].lower() != nom.lower()] + [rule])
    _state.pop(nom, None)
    from . import annulation
    annulation.record(f"règle « {nom} »", lambda: _save([r for r in load() if r["nom"] != nom]))
    return f"Règle « {nom} » en place : quand {declencheur}, {instruction}"


# --- détection ---------------------------------------------------------------
def _processes() -> set[str]:
    import psutil
    return {_norm(p.info["name"] or "").removesuffix(".exe") for p in psutil.process_iter(["name"])}


def _battery():
    import psutil
    return psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None


def _unseen_mail() -> list[dict]:
    from . import mail
    if not all(mail._creds()):
        return []
    box = mail._imap()
    try:
        box.select("INBOX", readonly=True)
        _, data = box.search(None, "UNSEEN")
        return mail._fetch(box, "INBOX", data[0].split()[-10:], 300)
    finally:
        try:
            box.logout()
        except Exception:
            pass


def check(now: float | None = None) -> list[tuple[dict, str]]:
    """Renvoie les (règle, contexte) à déclencher maintenant. Le premier passage sert de point de départ :
    il ne déclenche rien pour ce qui existait déjà."""
    global _mail_check
    now = now or time.time()
    fired: list[tuple[dict, str]] = []
    rules = load()
    procs = None
    mails = None
    for r in rules:
        st = _state.setdefault(r["nom"], {"init": False, "tirs": []})
        kind = r["declencheur"]
        try:
            if kind == "nouveau_fichier":
                folder = resolve(r.get("valeur") or "telechargements")
                pattern = (r.get("filtre") or "*").lower()
                current = {}
                for e in os.scandir(folder):
                    if e.is_file() and not e.name.lower().endswith(IGNORED) and fnmatch.fnmatch(e.name.lower(), pattern):
                        current[e.name] = e.stat().st_size
                known = st.setdefault("connus", set())
                waiting = st.setdefault("attente", {})
                if not st["init"]:
                    known.update(current)
                else:
                    for name, size in current.items():
                        if name in known:
                            continue
                        if waiting.get(name) == size and size > 0:        # taille stable : téléchargement fini
                            known.add(name)
                            waiting.pop(name, None)
                            fired.append((r, f"Nouveau fichier : {Path(folder) / name}"))
                        else:
                            waiting[name] = size
            elif kind in ("application_ouverte", "application_fermee"):
                procs = procs if procs is not None else _processes()
                key = _norm(r["valeur"]).removesuffix(".exe")
                running = any(key == p or key in p for p in procs)
                if st["init"] and running != st.get("etat"):
                    if running and kind == "application_ouverte":
                        fired.append((r, f"{r['valeur']} vient d'être lancé"))
                    if not running and kind == "application_fermee":
                        fired.append((r, f"{r['valeur']} vient d'être fermé"))
                st["etat"] = running
            elif kind == "batterie_sous":
                bat = _battery()
                low = bool(bat and not bat.power_plugged and bat.percent < float(r["valeur"]))
                if st["init"] and low and not st.get("etat"):
                    fired.append((r, f"Batterie à {bat.percent:.0f} %"))
                st["etat"] = low
            elif kind == "email_recu":
                if mails is None:
                    if now - _mail_check < 300 and st["init"]:           # la boîte est relevée toutes les 5 minutes
                        continue
                    mails = _unseen_mail()
                    _mail_check = now
                seen = st.setdefault("vus", set())
                word = _norm(r.get("filtre") or "")
                for m in mails:
                    ident = (m["de"], m["sujet"], m["date"])
                    if ident in seen:
                        continue
                    seen.add(ident)
                    if st["init"] and (not word or word in _norm(m["de"] + " " + m["sujet"])):
                        fired.append((r, f"E-mail reçu de {m['de']}, sujet « {m['sujet']} » (identifiant {m['id']}) : {m['texte'][:300]}"))
            st["init"] = True
        except Exception as e:
            if not st.get("erreur"):
                st["erreur"] = True
                runtime.log("erreur", f"règle {r['nom']} : {type(e).__name__} : {e}")
            st["init"] = True
    out = []
    for r, context in fired:
        st = _state[r["nom"]]
        st["tirs"] = [t for t in st["tirs"] if now - t < 3600]
        if len(st["tirs"]) >= MAX_PER_HOUR:
            continue
        st["tirs"].append(now)
        out.append((r, context))
    return out


def prompt(rule: dict, context: str) -> str:
    return f"[Règle « {rule['nom']} »] {context}. Consigne à appliquer maintenant : {rule['instruction']}"
