"""Installe et mesure le moteur local de Jarvis sur ce PC.

Relève la carte graphique, la mémoire et la version d'Ollama ; installe Ollama s'il manque (installateur
officiel) ; télécharge les modèles candidats (outils/modeles-candidats.yaml) ; crée pour chacun la variante à
64 000 jetons de contexte exigée par Hermes ; mesure le délai du premier mot, le débit, l'appel d'outil et
l'occupation de la carte ; écrit data/local-rapport.txt.

  python outils/installer_local.py            tout (une cinquantaine de Go à télécharger)
  python outils/installer_local.py --court    un seul petit modèle, pour un essai rapide
  options : --modeles a,b   --profils generaliste,rapide   --sans-telechargement   --oui   --contexte 64000
"""
from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import requests  # noqa: E402
import yaml  # noqa: E402

from jarvis import local  # noqa: E402
from jarvis.config import DATA, load_config  # noqa: E402

LINES: list[str] = []
QUESTION = "Explique en trois phrases, simplement, pourquoi le ciel est bleu."
TOOL = [{"type": "function", "function": {
    "name": "meteo", "description": "Donne la météo d'une ville.",
    "parameters": {"type": "object", "properties": {"ville": {"type": "string"}}, "required": ["ville"]}}}]


def say(text: str = "") -> None:
    print(text, flush=True)
    LINES.append(text)


def run(cmd: list[str], timeout: float = 30) -> str:
    try:
        flags = 0x08000000 if sys.platform == "win32" else 0
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=flags,
                             encoding="utf-8", errors="replace")
        return (out.stdout or out.stderr or "").strip()
    except (OSError, subprocess.SubprocessError) as e:
        return f"(échec : {type(e).__name__})"


def gpu() -> list[dict]:
    """Cartes NVIDIA : nom, mémoire totale et occupée (Mo), pilote. Vide s'il n'y en a pas."""
    if not shutil.which("nvidia-smi"):
        return []
    out = run(["nvidia-smi", "--query-gpu=name,memory.total,memory.used,driver_version",
               "--format=csv,noheader,nounits"])
    cards = []
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 4 and parts[1].isdigit():
            cards.append({"nom": parts[0], "total": int(parts[1]), "occupe": int(parts[2]), "pilote": parts[3]})
    return cards


def machine(config: dict) -> None:
    import psutil
    say("== Machine ==")
    say(f"Système : {platform.platform()}")
    say(f"Processeur : {platform.processor() or platform.machine()} ({psutil.cpu_count(logical=False)} cœurs, "
        f"{psutil.cpu_count()} fils)")
    mem = psutil.virtual_memory()
    say(f"Mémoire : {mem.total / 2**30:.1f} Go, dont {mem.available / 2**30:.1f} Go libres")
    try:
        free = shutil.disk_usage(Path.home()).free / 2**30
        say(f"Disque (dossier personnel) : {free:.0f} Go libres")
    except OSError:
        pass
    cards = gpu()
    if not cards:
        say("Carte graphique NVIDIA : aucune vue par nvidia-smi (les modèles tourneront sur le processeur)")
    for c in cards:
        say(f"Carte graphique : {c['nom']}, {c['total']} Mo, {c['occupe']} Mo occupés avant les essais, "
            f"pilote {c['pilote']}")
    say()


def wait_program(seconds: float) -> str | None:
    end = time.time() + seconds
    while time.time() < end:
        exe = local.program()
        if exe:
            return exe
        time.sleep(3)
    return local.program()


def install_ollama() -> str | None:
    """Installe Ollama sous Windows avec l'installateur officiel, sans fenêtre ni question."""
    import os
    import tempfile
    say("Ollama absent : téléchargement de l'installateur officiel (ollama.com/download/OllamaSetup.exe, environ 2 Go)…")
    setup = Path(tempfile.gettempdir()) / "OllamaSetup.exe"
    try:
        with requests.get("https://ollama.com/download/OllamaSetup.exe", stream=True, timeout=(15, 600)) as r:
            r.raise_for_status()
            with open(setup, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        say(f"  téléchargé : {setup.stat().st_size / 2**20:.0f} Mo")
        done = subprocess.run([str(setup), "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES"], timeout=1800)
        say(f"  installateur terminé (code {done.returncode})")
    except (OSError, requests.RequestException, subprocess.SubprocessError) as e:
        say(f"  échec : {type(e).__name__}: {e}")
    exe = wait_program(60)
    if not exe:
        for root in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", "")):
            for sub in ("Programs", ""):
                d = Path(root) / sub / "Ollama" if root else None
                if d:
                    say(f"  {d} : {'présent, ' + str(len(list(d.iterdir()))) + ' fichiers' if d.exists() else 'absent'}")
    return exe


def ensure_ollama(config: dict, install: bool) -> bool:
    say("== Ollama ==")
    exe = local.program()
    if not exe and install and sys.platform == "win32":
        exe = install_ollama()
    if not exe:
        say("Ollama n'est pas installé" + ("." if sys.platform == "win32" else
                                             " (installation automatique prévue sous Windows seulement)."))
        say("À faire : installer Ollama depuis https://ollama.com/download puis relancer ce script.")
        return False
    say(f"Programme : {exe}")
    shown = [ln for ln in run([exe, "--version"]).splitlines() if "version" in ln.lower()]
    say(f"Version du programme : {shown[-1].strip() if shown else 'inconnue'}")
    if not local.start(config, wait=40):
        say(f"Le service Ollama ne répond pas à {local.base(config)} : lancer Ollama depuis le menu Démarrer.")
        return False
    say(f"Service : répond à {local.base(config)}, version {local.version(config)}")
    names = local.models(config)
    say(f"Modèles déjà présents : {', '.join(names) or 'aucun'}")
    say()
    return True


def reglages_ollama(config: dict, accord: bool | None = None) -> bool:
    """Attention « flash » et cache de conversation en 8 bits : moins de mémoire de carte pour la même fenêtre.
    Posés pour le compte Windows, avec l'accord seulement ; un réglage déjà présent n'est jamais remplacé.
    accord : None = demander à l'écran. True si quelque chose a été posé (et Ollama relancé)."""
    say("== Réglages d'Ollama ==")
    manque = {}
    for nom, valeur in local.REGLAGES.items():
        deja = local.reglage_pose(nom)
        say(f"  {nom} : {deja + ' (déjà réglé, gardé)' if deja else 'pas réglé'}")
        if not deja:
            manque[nom] = valeur
    if local.reglage_pose("OLLAMA_FLASH_ATTENTION").lower() in ("0", "false"):
        manque.pop("OLLAMA_KV_CACHE_TYPE", None)            # il a coupé l'attention « flash » : l'autre n'aurait pas d'effet
    if not manque:
        say()
        return False
    voulu = ", ".join(f"{k}={v}" for k, v in manque.items())
    if sys.platform != "win32":
        say(f"  Posés tout seuls sous Windows seulement. Ici, lancer Ollama avec : {voulu}")
        say()
        return False
    if accord is None:
        accord = bool(sys.stdin and sys.stdin.isatty()) and input(
            f"Poser {voulu} ? Le modèle prendra un peu moins de place sur la carte ; Ollama sera relancé. (o/n) "
        ).strip().lower() in ("o", "oui", "y")
    if not accord:
        say(f"  Rien de changé. Pour les poser plus tard : Installer-local.bat --reglages ({voulu})")
        say()
        return False
    poses = [k for k, v in manque.items() if local.poser_reglage(k, v)]
    for k in manque:
        say(f"  {k} : {'posé et relu' if k in poses else 'ÉCHEC, pas gardé par Windows'}")
    if poses:
        for name in ("ollama app.exe", "ollama.exe"):       # il ne lit ces réglages qu'à son lancement
            run(["taskkill", "/F", "/T", "/IM", name])     # /T : avec le moteur qu'il a lancé, qui tient la carte
        time.sleep(1)
        say("  Ollama relancé." if local.start(config, wait=40) else
            "  Ollama ne répond pas encore : lance-le depuis le menu Démarrer.")
        say("  Pour revenir en arrière : " + " ; ".join(f'reg delete HKCU\\Environment /v {k} /f' for k in poses))
    say()
    return bool(poses)


def pull(config: dict, model: str) -> str:
    """Télécharge un modèle. Renvoie '' si tout va bien, sinon l'erreur."""
    t0, last = time.time(), 0.0
    try:
        with requests.post(local.base(config) + "/api/pull", json={"model": model, "stream": True}, stream=True,
                           timeout=(10, 600)) as r:
            if r.status_code >= 400:
                return f"refus {r.status_code} : {r.text[:150]}"
            for raw in r.iter_lines():
                if not raw:
                    continue
                ev = json.loads(raw)
                if ev.get("error"):
                    return str(ev["error"])[:200]
                if ev.get("total") and time.time() - last > 15:
                    last = time.time()
                    print(f"    {model} : {100 * ev.get('completed', 0) / ev['total']:.0f} % "
                          f"de {ev['total'] / 2**30:.1f} Go", flush=True)
    except (requests.RequestException, ValueError) as e:
        return f"{type(e).__name__}: {e}"
    print(f"    {model} : téléchargé en {time.time() - t0:.0f} s", flush=True)
    return ""


def chat(config: dict, model: str, messages: list, ctx: int | None, tools: list | None = None) -> dict:
    """Un échange en flux. Renvoie délai du premier mot, texte, appels d'outils et les mesures d'Ollama."""
    body = {"model": model, "messages": messages, "stream": True, "think": False, "keep_alive": "10m"}
    if ctx:
        body["options"] = {"num_ctx": ctx}
    if tools:
        body["tools"] = tools
    for attempt in range(2):
        t0 = time.time()
        first, text, calls, stats = None, "", [], {}
        with requests.post(local.base(config) + "/api/chat", json=body, stream=True, timeout=(10, 900)) as r:
            if r.status_code >= 400:
                err = r.text[:200]
                if "think" in err and "think" in body:      # modèle sans « réflexion » réglable
                    del body["think"]
                    continue
                return {"erreur": f"{r.status_code} : {err}"}
            for raw in r.iter_lines():
                if not raw:
                    continue
                ev = json.loads(raw)
                if ev.get("error"):
                    return {"erreur": str(ev["error"])[:200]}
                msg = ev.get("message") or {}
                if first is None and (msg.get("content") or msg.get("tool_calls")):
                    first = time.time() - t0
                text += msg.get("content") or ""
                calls += msg.get("tool_calls") or []
                if ev.get("done"):
                    stats = ev
        rate = stats.get("eval_count", 0) / (stats.get("eval_duration", 0) / 1e9) if stats.get("eval_duration") else 0
        return {"premier": first, "total": time.time() - t0, "texte": text.strip(), "appels": calls, "debit": rate,
                "chargement": stats.get("load_duration", 0) / 1e9, "jetons": stats.get("eval_count", 0),
                "consigne": stats.get("prompt_eval_count", 0), "lecture": stats.get("prompt_eval_duration", 0) / 1e9}
    return {"erreur": "réglage « think » refusé"}


def occupation(config: dict, model: str) -> str:
    """Où le modèle est chargé : part sur la carte, taille, fenêtre réellement chargée, mémoire de la carte."""
    for m in local.loaded(config):
        if local.same(m["nom"], model):
            part = 100 * m["carte"] / m["taille"] if m["taille"] else 0
            cards = gpu()
            card = f" ; carte : {cards[0]['occupe']} Mo occupés sur {cards[0]['total']}" if cards else ""
            where = "tout sur la carte" if part >= 99.5 else (f"{part:.0f} % sur la carte, le reste sur le processeur"
                                                              if part > 0 else "tout sur le processeur")
            return f"{m['taille'] / 2**30:.1f} Go chargés, {where}, fenêtre {m['contexte'] or '?'}{card}"
    return "modèle non chargé (occupation inconnue)"


def max_context(config: dict, model: str) -> int:
    try:
        info = requests.post(local.base(config) + "/api/show", json={"model": model}, timeout=30).json()
        return max([int(v) for k, v in (info.get("model_info") or {}).items() if k.endswith(".context_length")] or [0])
    except Exception:
        return 0


def variant_name(model: str, ctx: int) -> str:
    name = model.rsplit("/", 1)[-1]
    name = name if ":" in name else name + ":latest"
    return f"{name}-{ctx // 1000}k"


def real_load(config: dict, model: str, ctx: int) -> str:
    """La vraie charge de Jarvis : sa consigne et ses outils, puis une question de conversation. Dit combien de
    jetons le modèle lit, en combien de temps (première demande), et à quel débit il répond longuement."""
    from jarvis import tools
    from jarvis.brain import system_prompt
    from jarvis.tools import registry
    names = registry.pick("", int(ctx * 3.0 * 0.5))
    sent = tools.ollama_tools(names)
    r = chat(config, model, [{"role": "system", "content": system_prompt(config)},
                             {"role": "user", "content": "J'hésite entre partir en Bretagne ou dans les Alpes cet été. "
                                                         "Tu en penses quoi ?"}], ctx, sent)
    if r.get("erreur"):
        return f"ÉCHEC ({r['erreur']})"
    full = " ; FENÊTRE PLEINE, consigne tronquée" if r["consigne"] >= 0.95 * ctx else ""
    return (f"{len(sent)} outils, {r['consigne']} jetons lus en {r['lecture']:.1f} s{full} ; réponse de "
            f"{r['jetons']} jetons à {r['debit']:.0f} jetons/s, {r['total']:.0f} s en tout : {r['texte'][:400]!r}")


def choose(results: list[dict], profil: str, minimum: float) -> tuple[dict | None, str]:
    """Le modèle à garder pour ce profil : le premier de la liste (ordre de qualité) qui appelle l'outil et tient
    le débit minimal ; à défaut, le plus rapide de ceux qui appellent l'outil."""
    ok = [r for r in results if r.get("profil") == profil and r.get("ok") and r.get("outil")]
    if not ok:
        return None, "aucun candidat n'a réussi la mesure et l'appel d'outil"
    for r in ok:
        if r["debit"] >= minimum:
            return r, f"{r['debit']:.0f} jetons/s, au-dessus du minimum de {minimum:.0f}"
    best = max(ok, key=lambda r: r["debit"])
    return best, (f"aucun n'atteint {minimum:.0f} jetons/s ; le plus rapide fait {best['debit']:.0f} jetons/s : "
                  "utilisable, mais lent à la voix")


def measure(config: dict, profil: str, model: str, ctx_jarvis: int, ctx_hermes: int) -> dict:
    res = {"profil": profil, "modele": model, "ok": False}
    say(f"-- {model} (profil {profil}) --")
    local.unload_others(config)
    cold = chat(config, model, [{"role": "user", "content": QUESTION}], ctx_jarvis)
    if cold.get("erreur"):
        say(f"  ÉCHEC : {cold['erreur']}")
        return res
    warm = chat(config, model, [{"role": "user", "content": "Et pourquoi le coucher de soleil est-il rouge ? Deux phrases."}],
                ctx_jarvis)
    say(f"  Fenêtre de Jarvis ({ctx_jarvis}) : chargement {cold['chargement']:.1f} s ; premier mot à froid "
        f"{cold['premier'] or 0:.1f} s, à chaud {warm.get('premier') or 0:.2f} s ; débit {warm.get('debit') or cold['debit']:.0f} jetons/s")
    say(f"  Occupation : {occupation(config, model)}")
    say(f"  Français : {cold['texte'][:300]!r}")
    t = chat(config, model, [{"role": "user", "content": "Quel temps fait-il à Lyon ? Sers-toi de l'outil."}],
             ctx_jarvis, TOOL)
    calls = t.get("appels") or []
    good = any((c.get("function") or {}).get("name") == "meteo"
               and "lyon" in json.dumps((c.get("function") or {}).get("arguments") or {}).lower() for c in calls)
    say(f"  Appel d'outil : {'OUI' if good else 'NON'}"
        + ("" if good else f" ({t.get('erreur') or (t.get('texte') or '')[:100]!r})"))
    res.update(ok=True, premier=warm.get("premier") or 0, debit=warm.get("debit") or cold["debit"], outil=good)
    try:
        say(f"  En vrai (consigne et outils de Jarvis) : {real_load(config, model, ctx_jarvis)}")
        say(f"  Occupation en vrai : {occupation(config, model)}")
    except Exception as e:
        say(f"  En vrai : non mesuré ({type(e).__name__}: {e})")
    if not ctx_hermes:                              # --sans-hermes : pas de variante à 64 000 jetons
        say()
        return res
    biggest = max_context(config, model)
    if biggest and biggest < ctx_hermes:
        say(f"  Variante {ctx_hermes} : IMPOSSIBLE, la fenêtre maximale de ce modèle est {biggest} (trop peu pour Hermes)")
        res["hermes"] = "impossible"
        say()
        return res
    name = variant_name(model, ctx_hermes)
    try:
        r = requests.post(local.base(config) + "/api/create", timeout=600, json={
            "model": name, "from": model, "parameters": {"num_ctx": ctx_hermes}, "stream": False})
        created = r.status_code < 400 and local.present(name, local.models(config))
        err = "" if created else r.text[:150]
    except requests.RequestException as e:
        created, err = False, f"{type(e).__name__}: {e}"
    if not created:
        say(f"  Variante {name} : ÉCHEC de création ({err})")
        say()
        return res
    local.unload_others(config)
    big = chat(config, name, [{"role": "user", "content": QUESTION}], None)
    if big.get("erreur"):
        say(f"  Variante {name} : créée, mais ne se charge pas ({big['erreur']})")
        res["hermes"] = "ne se charge pas"
    else:
        where = occupation(config, name)
        say(f"  Variante {name} : chargement {big['chargement']:.1f} s, premier mot {big['premier'] or 0:.1f} s, "
            f"débit {big['debit']:.0f} jetons/s")
        say(f"  Occupation à {ctx_hermes} : {where}")
        res.update(hermes="tout sur la carte" if "tout sur la carte" in where else
                   ("processeur seul" if "tout sur le processeur" in where else "DÉBORDE sur le processeur"),
                   variante=name, debit_hermes=big["debit"])
    local.unload(config, name)
    say()
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description="Installe et mesure le moteur local de Jarvis.")
    ap.add_argument("--court", action="store_true", help="un seul petit modèle (essai rapide)")
    ap.add_argument("--modeles", default="", help="liste de modèles séparés par des virgules")
    ap.add_argument("--profils", default="", help="ne traiter que ces profils")
    ap.add_argument("--sans-telechargement", action="store_true")
    ap.add_argument("--sans-installation", action="store_true", help="ne pas installer Ollama s'il manque")
    ap.add_argument("--oui", action="store_true", help="ne rien demander")
    ap.add_argument("--contexte", type=int, default=0, help="fenêtre des variantes (défaut : celle du fichier, 64000)")
    ap.add_argument("--sans-hermes", action="store_true", help="ne pas créer ni mesurer la variante à 64 000 jetons")
    ap.add_argument("--choisir", action="store_true",
                    help="garder pour chaque profil mesuré le meilleur candidat, et activer ce profil s'il est assez vif")
    ap.add_argument("--reglages", action="store_true",
                    help="poser seulement les réglages utiles d'Ollama (attention flash, cache 8 bits), sans modèle")
    args = ap.parse_args()
    config = load_config()
    if args.reglages:
        if not ensure_ollama(config, install=False):
            return 2
        reglages_ollama(config, accord=True)
        return 0
    plan = yaml.safe_load((ROOT / "outils" / "modeles-candidats.yaml").read_text(encoding="utf-8"))
    ctx_hermes = 0 if args.sans_hermes else (args.contexte or int(plan.get("contexte_hermes", 64000)))
    ctx_jarvis = int(plan.get("contexte_jarvis", 8192))
    if args.modeles:
        todo = [("choisi", m.strip(), 0.0) for m in args.modeles.split(",") if m.strip()]
    elif args.court:
        todo = [("essai court", m, 0.0) for m in plan.get("court", [])]
    else:
        keep = [p.strip() for p in args.profils.split(",") if p.strip()]
        todo = [(profil, c["modele"], float(c.get("taille_go", 0))) for profil, items in plan["candidats"].items()
                if (profil in keep if keep else profil != "gros") for c in items if not c.get("option")]   # « gros » : meilleur_modele.py
    say(f"Rapport du moteur local de Jarvis — {time.strftime('%d/%m/%Y %H:%M')}"
        + (" — ESSAI COURT" if args.court else ""))
    say()
    machine(config)
    results: list[dict] = []
    code = 0
    try:
        if not ensure_ollama(config, install=not args.sans_installation):
            code = 2
        else:
            reglages_ollama(config, accord=False if args.oui or args.court else None)
            names = local.models(config)
            missing = [(p, m, g) for p, m, g in todo if not local.present(m, names)]
            if missing and not args.sans_telechargement:
                total = sum(g for _, _, g in missing)
                say(f"== Téléchargements : {len(missing)} modèles" + (f", environ {total:.0f} Go" if total else "") + " ==")
                if not args.oui and not args.court and sys.stdin and sys.stdin.isatty():
                    if input("Continuer ? (o/n) ").strip().lower() not in ("o", "oui", "y", ""):
                        say("Téléchargements refusés : seuls les modèles déjà présents sont mesurés.")
                        missing = []
                for _, m, _ in missing:
                    err = pull(config, m)
                    say(f"  {m} : {'téléchargé' if not err else 'ÉCHEC — ' + err}")
                say()
            names = local.models(config)
            say("== Mesures ==")
            for profil, m, _ in todo:
                if not local.present(m, names):
                    say(f"-- {m} (profil {profil}) : absent, non mesuré --")
                    say()
                    results.append({"profil": profil, "modele": m, "ok": False})
                    continue
                try:
                    results.append(measure(config, profil, m, ctx_jarvis, ctx_hermes))
                except Exception as e:
                    say(f"  ÉCHEC pendant la mesure : {type(e).__name__}: {e}")
                    say()
                    results.append({"profil": profil, "modele": m, "ok": False})
            local.unload_others(config)
            say("== Résumé ==")
            say("profil | modèle | premier mot | débit | outil | " + (f"à {ctx_hermes}" if ctx_hermes else "Hermes"))
            for r in results:
                if r["ok"]:
                    say(f"{r['profil']} | {r['modele']} | {r['premier']:.2f} s | {r['debit']:.0f} jetons/s | "
                        f"{'oui' if r['outil'] else 'NON'} | {r.get('hermes', 'non mesuré')}")
                else:
                    say(f"{r['profil']} | {r['modele']} | non mesuré")
            say()
            if args.choisir:
                from jarvis import config as _config
                minimum = float(plan.get("debit_min", 12))
                for profil in dict.fromkeys(p for p, _, _ in todo):
                    best, why = choose(results, profil, minimum)
                    if best is None:
                        say(f"Profil {profil} : rien de changé ({why}).")
                        continue
                    _config.save_model(profil, best["modele"])
                    say(f"Profil {profil} : {best['modele']} gardé ({why}).")
                    if best["debit"] >= minimum:
                        _config.save_setting("cerveau", "profil", profil)
                        say(f"Profil {profil} ACTIVÉ : relance Jarvis. Pour revenir : « passe en mode généraliste ».")
                    else:
                        say(f"Profil {profil} NON activé d'office (trop lent pour la voix) : « passe en mode {profil} » "
                            "pour l'essayer quand même.")
                say()
            say("Le choix des modèles se fait d'après ce rapport (qualité du français à lire dans les réponses "
                "ci-dessus) ; rien n'a été changé dans config.yaml.")
            if not any(r["ok"] for r in results):
                code = 3
    finally:
        DATA.mkdir(exist_ok=True)
        (DATA / "local-rapport.txt").write_text("\n".join(LINES) + "\n", encoding="utf-8")
        print(f"\nRapport écrit : {DATA / 'local-rapport.txt'}")
    return code


if __name__ == "__main__":
    sys.exit(main())
