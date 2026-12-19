"""Missions de fond : travaux longs confiés à un second Claude (Claude Code) pendant que Jarvis reste disponible."""
from __future__ import annotations

import asyncio
import os
import re
import threading
import time

from .files import resolve
from .registry import runtime, tool

_missions: dict[str, dict] = {}


def _workdir(nom: str):
    d = resolve("documents") / "Jarvis" / "missions" / nom
    d.mkdir(parents=True, exist_ok=True)
    return d


async def _run(m: dict) -> None:
    import claude_agent_sdk as sdk
    cfg = runtime.config.get("missions", {})
    allowed = ["Read", "Write", "Edit", "Glob", "Grep", "WebSearch", "WebFetch"]
    if cfg.get("terminal", False):
        allowed.append("Bash")
    options = sdk.ClaudeAgentOptions(
        system_prompt=("Tu es un agent de fond lancé par l'assistant Jarvis sur le PC Windows de l'utilisateur. "
                       "Mène la mission jusqu'au bout sans poser de questions : fais des choix raisonnables et "
                       "note-les. Travaille dans le dossier courant sauf indication contraire. Termine par un "
                       "compte rendu en français de quelques phrases : ce qui est fait, où sont les fichiers, "
                       "ce qui reste à faire."),
        model=cfg.get("modele", "sonnet"),
        tools=allowed, allowed_tools=allowed,
        permission_mode="acceptEdits",
        setting_sources=[],
        cwd=str(m["dossier"]),
        max_turns=int(cfg.get("etapes_max", 80)),
    )
    result = ""
    async for msg in sdk.query(prompt=m["description"], options=options):
        if isinstance(msg, sdk.AssistantMessage):
            for b in msg.content:
                if isinstance(b, sdk.ToolUseBlock):
                    m["etapes"] += 1
                    m["derniere"] = b.name
                elif isinstance(b, sdk.TextBlock) and b.text.strip():
                    result = b.text
        elif isinstance(msg, sdk.ResultMessage):
            if msg.is_error:
                raise RuntimeError(f"{msg.subtype} {msg.result or ''}")
            result = msg.result or result
    m["resultat"] = result


def _thread(m: dict) -> None:
    from ..brain import isolate_env
    isolate_env()                                                   # forfait, jamais l'API
    loop = asyncio.new_event_loop()
    m["loop"] = loop
    try:
        m["task"] = loop.create_task(_run(m))
        loop.run_until_complete(m["task"])
        m["etat"] = "terminée"
    except asyncio.CancelledError:
        m["etat"] = "arrêtée"
    except Exception as e:
        m["etat"] = "échouée"
        m["resultat"] = f"{type(e).__name__}: {e}"
    finally:
        loop.close()
    m["fin"] = time.time()
    try:
        (m["dossier"] / "compte_rendu.md").write_text(
            f"# Mission {m['nom']} ({m['etat']})\n\n## Demande\n{m['description']}\n\n## Compte rendu\n{m['resultat']}\n",
            encoding="utf-8")
    except OSError:
        pass
    if m["etat"] != "arrêtée":
        runtime.notify(f"Mission {m['nom']} {m['etat']}. {m['resultat'][:400]}")


@tool("lancer_mission",
      "Confie un travail LONG à un agent de fond (plusieurs minutes : recherche approfondie avec rapport, "
      "écriture d'un programme ou d'un site, tri ou analyse d'un gros dossier, rédaction d'un document). "
      "L'agent travaille seul dans son dossier pendant que tu restes disponible ; l'utilisateur est prévenu "
      "à la fin. Rédige une description complète et autonome : objectif, contraintes, livrable attendu.",
      {"nom": {"type": "string", "description": "Nom court sans espaces (ex. 'comparatif_pc')."},
       "description": {"type": "string"},
       "dossier": {"type": "string", "description": "Dossier de travail (défaut : Documents/Jarvis/missions/<nom>)."}},
      ["nom", "description"],
      confirm=lambda a: f"Lancer la mission de fond « {a['nom']} » ? Elle consommera une partie du forfait.")
def lancer_mission(nom: str, description: str, dossier: str = "") -> str:
    nom = re.sub(r"[^\w-]", "_", nom.strip())[:40] or "mission"
    from .registry import runtime
    brain = getattr(runtime.core, "brain", None)
    kind = (runtime.config.get("cerveau") or {}).get("fournisseur")
    if kind == "ollama" or (kind == "mixte" and not getattr(brain, "renfort", lambda: False)()):
        return ("ERREUR : les missions de fond passent par Claude, en ligne, et Jarvis est en mode local : rien "
                "ne part sans l'accord de l'utilisateur. Fais le travail toi-même avec tes outils, ou dis-lui "
                "qu'il peut autoriser Claude (« tu peux repasser par Claude », en mode mixte).")
    if nom in _missions and _missions[nom]["etat"] == "en cours":
        return f"ERREUR : une mission « {nom} » est déjà en cours."
    folder = resolve(dossier) if dossier else _workdir(nom)
    folder.mkdir(parents=True, exist_ok=True)
    m = {"nom": nom, "description": description, "dossier": folder, "etat": "en cours", "debut": time.time(),
         "etapes": 0, "derniere": "", "resultat": ""}
    _missions[nom] = m
    threading.Thread(target=_thread, args=(m,), daemon=True).start()
    return f"Mission « {nom} » lancée dans {folder}. Je préviendrai quand elle sera terminée."


@tool("missions", "État des missions de fond (en cours et terminées), ou arrêt d'une mission.",
      {"action": {"type": "string", "enum": ["etat", "arreter"]}, "nom": {"type": "string"}}, ["action"])
def missions(action: str, nom: str = "") -> str:
    if action == "arreter":
        m = _missions.get(nom)
        if not m or m["etat"] != "en cours":
            return f"ERREUR : aucune mission en cours nommée '{nom}'."
        m["loop"].call_soon_threadsafe(m["task"].cancel)
        return f"Arrêt de la mission « {nom} » demandé."
    if not _missions:
        return "Aucune mission lancée depuis le démarrage."
    lines = []
    for m in _missions.values():
        dur = int((m.get("fin") or time.time()) - m["debut"]) // 60
        line = f"- {m['nom']} : {m['etat']} ({dur} min, {m['etapes']} actions) — dossier {m['dossier']}"
        if m["etat"] == "en cours" and m["derniere"]:
            line += f" — en train d'utiliser {m['derniere']}"
        if m["resultat"]:
            line += f"\n  {m['resultat'][:600]}"
        lines.append(line)
    return "\n".join(lines)


# --------------------------------------------------------------------------- tâches longues orchestrées (0.40)
def _said_claude() -> bool:
    import unicodedata
    f = unicodedata.normalize("NFKD", (runtime.phrase or "").lower()).encode("ascii", "ignore").decode()
    return bool(re.search(r"\b(?:avec|par|via|utilise|demande a) (?:claude|clode|claud)\b", f))


@tool("lancer_tache_longue",
      "Lance une TÂCHE LONGUE de recherche et de rédaction, menée seule en fond, même pendant des heures : "
      "recherche sur Internet, lecture des pages, images libres, rédaction contrôlée section par section, puis un "
      "PDF soigné (sommaire, photos, sources) et/ou une page interactive dans Documents/Jarvis/<sujet>. "
      "Pour « fais-moi un PDF / un dossier / un rapport / un guide complet sur… », « une page interactive sur… », "
      "« renseigne-toi à fond sur… et fais-m'en un document ». PRÉFÈRE cet outil à lancer_mission, lancer_travail "
      "et confier_a_hermes pour tout document à rechercher et rédiger. Reprise automatique après un arrêt ; "
      "il est prévenu à la fin.",
      {"sujet": {"type": "string", "description": "Le sujet en quelques mots (sert de nom au dossier)."},
       "demande": {"type": "string", "description": "Sa demande complète, avec ses consignes (photos, public, ton…)."},
       "livrables": {"type": "string", "description": "'pdf', 'html' (page interactive) ou 'pdf,html' (défaut)."},
       "pages": {"type": "integer", "description": "Nombre de pages voulu, s'il l'a dit."},
       "sections": {"type": "integer", "description": "Nombre de parties voulu, s'il l'a dit."}},
      ["sujet"])
def lancer_tache_longue(sujet: str, demande: str = "", livrables: str = "pdf,html", pages: int = 0,
                        sections: int = 0) -> str:
    from .. import orchestre
    kind = (runtime.config.get("cerveau") or {}).get("fournisseur")
    claude = True if _said_claude() and kind != "ollama" else None     # « avec Claude » dit par lui = son accord
    t = orchestre.lancer(sujet, demande or runtime.phrase or sujet, livrables, pages, sections, claude=claude,
                         core=runtime.core)
    orchestre.montrer_progression(t)
    how = "avec Claude pour la rédaction" if t["claude"] else "en local"
    return (f"Tâche longue « {t['sujet']} » lancée ({how}), dossier {t['dossier']}. Dis-lui en une phrase que tu "
            "t'en occupes et que tu le préviendras à la fin ; il peut demander « où en est ma tâche ? ».")


@tool("tache_longue",
      "Suivi des tâches longues (documents recherchés et rédigés en fond) : etat (où en est-elle, avec l'encadré "
      "de progression), detail (plan, étapes, sources, fichiers : pour en parler avec lui), pause, reprendre, "
      "annuler. 'nom' = un mot du sujet si plusieurs tâches.",
      {"action": {"type": "string", "enum": ["etat", "detail", "pause", "reprendre", "annuler"]},
       "nom": {"type": "string"}}, ["action"])
def tache_longue(action: str = "etat", nom: str = "") -> str:
    from .. import orchestre
    if action in ("pause", "reprendre", "annuler"):
        return orchestre.changer(action, nom)
    data = orchestre.load()
    t = orchestre._find(data, nom) or orchestre._find(data, nom, states=tuple(orchestre.LIBELLES))
    if t is None:
        return "Aucune tâche longue" + (f" pour « {nom} »." if nom else " lancée.")
    orchestre.montrer_progression(t)
    if action == "detail":
        return orchestre.resume(t, detail=True)
    others = [x for x in data["taches"] if x["etat"] in orchestre.OUVERTES and x is not t]
    return orchestre.resume(t) + "".join(f"\nAussi : {orchestre.resume(x)}" for x in others[-3:])
